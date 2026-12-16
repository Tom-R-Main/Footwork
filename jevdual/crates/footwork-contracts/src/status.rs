use std::collections::BTreeSet;
use std::fmt;

use serde::Deserialize;

use crate::action::{ActionResult, decode_action};
use crate::envelope::{
    ContractError, EFFECT_VERIFICATION_NOT_ASSERTED, JsonObjectOnly, decode_envelope,
    validate_nonempty, validate_optional_nonempty, validate_vec_nonempty,
};
use crate::proof::BindingHashes;
use crate::schema::STOP_SCHEMA_V1;

/// Supported closed-take export binding schema identifier.
pub const BINDING_SCHEMA_V1: &str = "footwork.binding/1";

/// Supported offline take-proof verdict schema identifier.
pub const PROOF_VERDICT_SCHEMA_V1: &str = "footwork.proof_verdict/1";

const EXPECTED_EXPORT_FILES: [&str; 4] = [
    "session.jsonl",
    "pointer-gestures.jsonl",
    "take-events.jsonl",
    "take-binding.json",
];

/// Summary of an ordinary session's retained `pending` record.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PendingOperation {
    pub redacted: bool,
    pub op: Option<String>,
    pub line: Option<String>,
    pub dispatched: Option<bool>,
    pub driver_effect: Option<String>,
    pub error: Option<String>,
    pub code: Option<String>,
    pub partial: bool,
    pub release_status: Option<String>,
    pub release_uncertain: bool,
    pub operation_id: Option<String>,
    pub action_id: Option<String>,
    pub observation: Option<String>,
    pub mutation_class: Option<String>,
    pub step: Option<u64>,
}

/// Summary of filmed session metadata reported by ordinary `status`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct FilmedStatus {
    pub profile: Option<String>,
    pub take_ended: Option<String>,
}

/// Ordinary (non-durable) session status payload from `footwork --json status`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct OrdinarySessionStatus {
    pub session: String,
    pub session_id: Option<String>,
    pub status: String,
    pub mode: String,
    pub app: String,
    pub pid: Option<i64>,
    pub window_id: Option<i64>,
    pub posture: String,
    pub step: u64,
    pub task: String,
    pub requirements: Vec<String>,
    pub snapshot_id: Option<String>,
    pub coordination_token: Option<String>,
    pub filmed: Option<FilmedStatus>,
    pub memory: Vec<String>,
    pub pending: Option<PendingOperation>,
}

/// Projected operation details embedded in a durable operation receipt.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct DurableOperationProjection {
    pub op: Option<String>,
    pub dispatched: Option<bool>,
    pub driver_effect: Option<String>,
    pub operation_id: Option<String>,
    pub action_id: Option<String>,
    pub take_id: Option<String>,
    pub observation: Option<String>,
    pub error: Option<String>,
}

/// One durable operation row in `operations[]` or `domain_unresolved[]`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct DurableOperationReceipt {
    pub operation_id: String,
    pub client_token: Option<String>,
    pub state: String,
    pub disposition: Option<String>,
    pub phase: Option<String>,
    pub reservation: Option<String>,
    pub projection: Option<DurableOperationProjection>,
    pub error: Option<String>,
    pub protocol: Option<String>,
}

impl DurableOperationReceipt {
    /// Returns `true` when this durable operation is still dispatching or unknown.
    #[must_use]
    pub fn is_unresolved(&self) -> bool {
        matches!(self.state.as_str(), "dispatching" | "unknown")
    }
}

/// Durable authority session status payload from `footwork --json status`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct DurableSessionStatus {
    pub authority: String,
    pub session_id: String,
    pub operations: Vec<DurableOperationReceipt>,
    pub domain_unresolved: Vec<DurableOperationReceipt>,
}

/// Discriminated session status payload supporting both ordinary and durable authority modes.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SessionStatusKind {
    Ordinary(Box<OrdinarySessionStatus>),
    Durable(DurableSessionStatus),
}

/// Validated `footwork --json [--action-result] status` response.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SessionStatus {
    pub kind: SessionStatusKind,
    pub action: Option<ActionResult>,
}

impl SessionStatus {
    #[must_use]
    pub const fn is_durable(&self) -> bool {
        matches!(self.kind, SessionStatusKind::Durable(_))
    }

    #[must_use]
    pub fn ordinary(&self) -> Option<&OrdinarySessionStatus> {
        match &self.kind {
            SessionStatusKind::Ordinary(status) => Some(status),
            SessionStatusKind::Durable(_) => None,
        }
    }

    #[must_use]
    pub const fn durable(&self) -> Option<&DurableSessionStatus> {
        match &self.kind {
            SessionStatusKind::Durable(status) => Some(status),
            SessionStatusKind::Ordinary(_) => None,
        }
    }

    #[must_use]
    pub const fn action(&self) -> Option<&ActionResult> {
        self.action.as_ref()
    }

    /// Returns the session reference reported by status or its embedded action projection.
    #[must_use]
    pub fn session_ref(&self) -> Option<&str> {
        match &self.kind {
            SessionStatusKind::Durable(durable) => Some(durable.session_id.as_str()),
            SessionStatusKind::Ordinary(ordinary) => ordinary
                .session_id
                .as_deref()
                .or_else(|| self.action.as_ref().and_then(ActionResult::session_ref)),
        }
    }

    /// Returns `true` if ordinary `pending` is set, or durable `domain_unresolved` / operations
    /// contain any unresolved item.
    #[must_use]
    pub fn has_pending_or_unresolved(&self) -> bool {
        match &self.kind {
            SessionStatusKind::Ordinary(ordinary) => ordinary.pending.is_some(),
            SessionStatusKind::Durable(durable) => {
                !durable.domain_unresolved.is_empty()
                    || durable
                        .operations
                        .iter()
                        .any(DurableOperationReceipt::is_unresolved)
            }
        }
    }

    /// Returns `true` when status or its embedded action projection signals uncertain input release.
    #[must_use]
    pub fn release_uncertain(&self) -> bool {
        let pending_uncertain = self
            .ordinary()
            .and_then(|o| o.pending.as_ref())
            .is_some_and(|pending| {
                pending.release_uncertain
                    || pending.code.as_deref() == Some("release_uncertain")
                    || pending.release_status.as_deref() == Some("uncertain")
            });
        let action_uncertain = self
            .action
            .as_ref()
            .is_some_and(|a| a.code() == Some("release_uncertain"));
        pending_uncertain || action_uncertain
    }
}

/// Active, waiting, revoked, or orphaned request row from `footwork --json control status`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ControlRequest {
    pub seq: Option<i64>,
    pub token: String,
    pub owner: String,
    pub desktop: String,
    pub resources: Vec<String>,
    pub state: String,
    pub reservation: String,
    pub pid: i64,
    pub inherited: bool,
}

/// Reservation row from `footwork --json control status`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ControlReservation {
    pub token: String,
    pub owner: String,
    pub desktop: String,
    pub resources: Vec<String>,
    pub state: String,
    pub owner_pid: Option<i64>,
    pub creator_alive: Option<bool>,
    pub owner_alive: Option<bool>,
}

/// Validated response from `footwork --json control status`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ControlStatus {
    pub requests: Vec<ControlRequest>,
    pub reservations: Vec<ControlReservation>,
}

impl ControlStatus {
    pub fn orphaned_requests(&self) -> impl Iterator<Item = &ControlRequest> {
        self.requests.iter().filter(|req| req.state == "orphaned")
    }

    pub fn active_requests(&self) -> impl Iterator<Item = &ControlRequest> {
        self.requests.iter().filter(|req| req.state == "active")
    }
}

/// Cooperative stop settlement state reported by `footwork.stop/1`.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum StopSettlement {
    Pending,
    NoActiveCommand,
}

impl StopSettlement {
    #[must_use]
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Pending => "pending",
            Self::NoActiveCommand => "no_active_command",
        }
    }

    fn parse(raw: &str) -> Result<Self, ContractError> {
        match raw {
            "pending" => Ok(Self::Pending),
            "no_active_command" => Ok(Self::NoActiveCommand),
            _ => Err(ContractError::InvalidField {
                field: "data.settlement",
                reason: "settlement must be pending or no_active_command",
            }),
        }
    }
}

impl fmt::Display for StopSettlement {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_str())
    }
}

/// Validated acknowledgement from `footwork --json stop` (`footwork.stop/1`).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct StopAck {
    pub schema: String,
    pub acknowledged: bool,
    pub stop_id: String,
    pub session_ref: Option<String>,
    pub operation_id: Option<String>,
    pub revoked_tokens: Vec<String>,
    pub settlement: StopSettlement,
}

/// Boundary kind for `footwork --json take begin|end`.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum TakeBoundaryKind {
    Begin,
    End,
}

impl TakeBoundaryKind {
    #[must_use]
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Begin => "begin",
            Self::End => "end",
        }
    }

    fn parse(raw: &str) -> Result<Self, ContractError> {
        match raw {
            "begin" => Ok(Self::Begin),
            "end" => Ok(Self::End),
            _ => Err(ContractError::InvalidField {
                field: "data.boundary",
                reason: "boundary must be begin or end",
            }),
        }
    }
}

impl fmt::Display for TakeBoundaryKind {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_str())
    }
}

/// Validated response from `footwork --json take begin` or `take end`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct TakeBoundary {
    pub take: String,
    pub boundary: TakeBoundaryKind,
    pub clock: String,
    pub ledger: String,
}

/// Validated `footwork.binding/1` summary embedded in `footwork --json take export`.
#[derive(Debug, Clone, PartialEq)]
pub struct TakeBindingSummary {
    pub schema: String,
    pub take: String,
    pub clock: String,
    pub window_id: i64,
    pub window: [f64; 4],
    pub content: [f64; 4],
    pub media_sha256: String,
    pub capture_sha256: String,
    pub frames_sha256: String,
    pub session_sha256: String,
    pub gestures_sha256: String,
    pub events_sha256: String,
}

/// Validated response from `footwork --json take export`.
#[derive(Debug, Clone, PartialEq)]
pub struct TakeExportOutput {
    pub output: String,
    pub files: Vec<String>,
    pub binding: TakeBindingSummary,
}

/// Validated response from `footwork --json start`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct StartSessionOutput {
    pub session: String,
    pub mode: String,
    pub app: String,
    pub pid: Option<i64>,
    pub window_id: Option<i64>,
    pub posture: String,
    pub step: u64,
    pub snapshot_id: Option<String>,
    pub title: Option<String>,
    pub url: Option<String>,
    pub elements_count: Option<u64>,
    pub elements_complete: Option<bool>,
    pub coordination_token: Option<String>,
    pub filmed: Option<FilmedStatus>,
    pub take: Option<String>,
    pub authority: Option<String>,
    pub session_id: Option<String>,
    pub browser_tab: Option<String>,
}

impl StartSessionOutput {
    #[must_use]
    pub const fn is_durable(&self) -> bool {
        self.authority.is_some()
    }

    #[must_use]
    pub fn session_ref(&self) -> Option<&str> {
        self.session_id.as_deref()
    }

    #[must_use]
    pub fn snapshot_id(&self) -> Option<&str> {
        self.snapshot_id.as_deref()
    }
}

/// Validated response from `footwork --json done`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct DoneOutput {
    pub closed: bool,
    pub status: Option<String>,
    pub session: Option<String>,
    pub answer: Option<String>,
    pub band: Option<String>,
    pub judge_skipped: bool,
    pub effect_verification: String,
    pub reason: Option<String>,
}

/// Validated `footwork.proof_verdict/1` response from `footwork --json take verify`.
///
/// [`Self::structural_only`] is always `true`: passing offline verification establishes
/// binding, integrity, schema, and clock consistency, not visual video quality or
/// application-level success.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ProofVerdict {
    pub schema: String,
    pub valid: bool,
    pub structural_only: bool,
    pub backend: Option<String>,
    pub error_kind: Option<String>,
    pub take_id: Option<String>,
    pub clock: Option<String>,
    pub window_id: Option<i64>,
    pub take_start_ns: Option<i64>,
    pub take_end_ns: Option<i64>,
    pub action_count: Option<u64>,
    pub interrupted_action_count: Option<u64>,
    pub gesture_count: Option<u64>,
    pub unassessed_gesture_count: Option<u64>,
    pub session_line_count: Option<u64>,
    pub event_line_count: Option<u64>,
    pub external_recorder_verified: Option<bool>,
    pub hashes: Option<BindingHashes>,
}

/// Decode `footwork --json [--action-result] status`, validating any embedded
/// `data.action` strictly through [`decode_action`].
pub fn decode_session_status(bytes: &[u8]) -> Result<SessionStatus, ContractError> {
    let envelope = decode_envelope::<RawSessionStatus>(bytes)?;
    if envelope.exit_code != 0 {
        return Err(ContractError::InvalidField {
            field: "exit_code",
            reason: "session status envelope did not succeed",
        });
    }
    let action = decode_action(bytes)?;
    let raw = envelope.data.ok_or(ContractError::MissingData("data"))?;

    let has_durable_keys =
        raw.authority.is_some() || raw.operations.is_some() || raw.domain_unresolved.is_some();
    let has_ordinary_keys = raw.session.is_some()
        || raw.status.is_some()
        || raw.mode.is_some()
        || raw.app.is_some()
        || raw.posture.is_some()
        || raw.step.is_some()
        || raw.task.is_some()
        || raw.requirements.is_some()
        || raw.memory.is_some()
        || raw.pending.is_some();

    if has_durable_keys && has_ordinary_keys {
        return Err(ContractError::InvalidField {
            field: "data",
            reason: "session status cannot mix durable authority and ordinary status fields",
        });
    }

    if has_durable_keys {
        let authority = validate_nonempty(
            raw.authority
                .ok_or(ContractError::MissingData("data.authority"))?,
            "data.authority",
        )?;
        let session_id = validate_nonempty(
            raw.session_id
                .ok_or(ContractError::MissingData("data.session_id"))?,
            "data.session_id",
        )?;
        let raw_ops = raw
            .operations
            .ok_or(ContractError::MissingData("data.operations"))?;
        let raw_unresolved = raw
            .domain_unresolved
            .ok_or(ContractError::MissingData("data.domain_unresolved"))?;
        let operations = decode_durable_operations(raw_ops, "data.operations")?;
        let domain_unresolved =
            decode_durable_operations(raw_unresolved, "data.domain_unresolved")?;

        if let Some(action_ref) = action.as_ref().and_then(|a| a.session_ref())
            && action_ref != session_id
        {
            return Err(ContractError::InvalidField {
                field: "data.action.session_ref",
                reason: "action session_ref disagrees with durable session_id",
            });
        }

        return Ok(SessionStatus {
            kind: SessionStatusKind::Durable(DurableSessionStatus {
                authority,
                session_id,
                operations,
                domain_unresolved,
            }),
            action,
        });
    }

    let session = validate_nonempty(
        raw.session
            .ok_or(ContractError::MissingData("data.session"))?,
        "data.session",
    )?;
    let session_id = validate_optional_nonempty(raw.session_id, "data.session_id")?;
    let status = validate_nonempty(
        raw.status
            .ok_or(ContractError::MissingData("data.status"))?,
        "data.status",
    )?;
    let mode = validate_nonempty(
        raw.mode.ok_or(ContractError::MissingData("data.mode"))?,
        "data.mode",
    )?;
    let app = validate_nonempty(
        raw.app.ok_or(ContractError::MissingData("data.app"))?,
        "data.app",
    )?;
    let posture = validate_nonempty(
        raw.posture
            .ok_or(ContractError::MissingData("data.posture"))?,
        "data.posture",
    )?;
    let step = raw.step.ok_or(ContractError::MissingData("data.step"))?;
    let task = raw.task.ok_or(ContractError::MissingData("data.task"))?;
    let snapshot_id = validate_optional_nonempty(raw.snapshot_id, "data.snapshot_id")?;
    let coordination_token =
        validate_optional_nonempty(raw.coordination_token, "data.coordination_token")?;
    let filmed = match raw.filmed {
        None => None,
        Some(JsonObjectOnly(f)) => Some(FilmedStatus {
            profile: validate_optional_nonempty(f.profile, "data.filmed.profile")?,
            take_ended: validate_optional_nonempty(f.take_ended, "data.filmed.take_ended")?,
        }),
    };
    let pending = match raw.pending {
        None => None,
        Some(JsonObjectOnly(p)) => Some(PendingOperation {
            redacted: p.redacted,
            op: validate_optional_nonempty(p.op, "data.pending.op")?,
            line: p.line,
            dispatched: p.dispatched,
            driver_effect: validate_optional_nonempty(
                p.driver_effect,
                "data.pending.driver_effect",
            )?,
            error: p.error,
            code: validate_optional_nonempty(p.code, "data.pending.code")?,
            partial: p.partial,
            release_status: validate_optional_nonempty(
                p.release_status,
                "data.pending.release_status",
            )?,
            release_uncertain: p.release_uncertain,
            operation_id: validate_optional_nonempty(p.operation_id, "data.pending.operation_id")?,
            action_id: validate_optional_nonempty(p.action_id, "data.pending.action_id")?,
            observation: validate_optional_nonempty(p.observation, "data.pending.observation")?,
            mutation_class: validate_optional_nonempty(
                p.mutation_class,
                "data.pending.mutation_class",
            )?,
            step: p.step,
        }),
    };

    if let (Some(sid), Some(action_ref)) = (
        session_id.as_deref(),
        action.as_ref().and_then(|a| a.session_ref()),
    ) && sid != action_ref
    {
        return Err(ContractError::InvalidField {
            field: "data.action.session_ref",
            reason: "action session_ref disagrees with session_id",
        });
    }

    Ok(SessionStatus {
        kind: SessionStatusKind::Ordinary(Box::new(OrdinarySessionStatus {
            session,
            session_id,
            status,
            mode,
            app,
            pid: raw.pid,
            window_id: raw.window_id,
            posture,
            step,
            task,
            requirements: raw.requirements.unwrap_or_default(),
            snapshot_id,
            coordination_token,
            filmed,
            memory: raw.memory.unwrap_or_default(),
            pending,
        })),
        action,
    })
}

fn decode_durable_operations(
    rows: Vec<JsonObjectOnly<RawDurableOperation>>,
    list_field: &'static str,
) -> Result<Vec<DurableOperationReceipt>, ContractError> {
    let mut out = Vec::with_capacity(rows.len());
    for JsonObjectOnly(row) in rows {
        let operation_id = validate_nonempty(row.operation_id, list_field)?;
        let state = validate_nonempty(row.state, list_field)?;
        let client_token = validate_optional_nonempty(row.client_token, list_field)?;
        let disposition = validate_optional_nonempty(row.disposition, list_field)?;
        let phase = validate_optional_nonempty(row.phase, list_field)?;
        let reservation = validate_optional_nonempty(row.reservation, list_field)?;
        let protocol = validate_optional_nonempty(row.protocol, list_field)?;
        let projection = match row.projection {
            None => None,
            Some(JsonObjectOnly(proj)) => Some(DurableOperationProjection {
                op: validate_optional_nonempty(proj.op, list_field)?,
                dispatched: proj.dispatched,
                driver_effect: validate_optional_nonempty(proj.driver_effect, list_field)?,
                operation_id: validate_optional_nonempty(proj.operation_id, list_field)?,
                action_id: validate_optional_nonempty(proj.action_id, list_field)?,
                take_id: validate_optional_nonempty(proj.take_id, list_field)?,
                observation: validate_optional_nonempty(proj.observation, list_field)?,
                error: proj.error,
            }),
        };
        out.push(DurableOperationReceipt {
            operation_id,
            client_token,
            state,
            disposition,
            phase,
            reservation,
            projection,
            error: row.error,
            protocol,
        });
    }
    Ok(out)
}

/// Decode `footwork --json control status`.
pub fn decode_control_status(bytes: &[u8]) -> Result<ControlStatus, ContractError> {
    let envelope = decode_envelope::<RawControlStatus>(bytes)?;
    if envelope.exit_code != 0 {
        return Err(ContractError::InvalidField {
            field: "exit_code",
            reason: "control status envelope did not succeed",
        });
    }
    let raw = envelope.data.ok_or(ContractError::MissingData("data"))?;

    let mut requests = Vec::with_capacity(raw.requests.len());
    for JsonObjectOnly(req) in raw.requests {
        requests.push(ControlRequest {
            seq: req.seq,
            token: validate_nonempty(req.token, "data.requests[].token")?,
            owner: validate_nonempty(req.owner, "data.requests[].owner")?,
            desktop: validate_nonempty(req.desktop, "data.requests[].desktop")?,
            resources: validate_vec_nonempty(req.resources, "data.requests[].resources[]")?,
            state: validate_nonempty(req.state, "data.requests[].state")?,
            reservation: req.reservation,
            pid: req.pid,
            inherited: req.inherited,
        });
    }

    let mut reservations = Vec::with_capacity(raw.reservations.len());
    for JsonObjectOnly(res) in raw.reservations {
        reservations.push(ControlReservation {
            token: validate_nonempty(res.token, "data.reservations[].token")?,
            owner: validate_nonempty(res.owner, "data.reservations[].owner")?,
            desktop: validate_nonempty(res.desktop, "data.reservations[].desktop")?,
            resources: validate_vec_nonempty(res.resources, "data.reservations[].resources[]")?,
            state: validate_nonempty(res.state, "data.reservations[].state")?,
            owner_pid: res.owner_pid,
            creator_alive: res.creator_alive,
            owner_alive: res.owner_alive,
        });
    }

    Ok(ControlStatus {
        requests,
        reservations,
    })
}

/// Decode `footwork --json stop` (`footwork.stop/1`).
pub fn decode_stop_ack(bytes: &[u8]) -> Result<StopAck, ContractError> {
    let envelope = decode_envelope::<RawStopAck>(bytes)?;
    if envelope.exit_code != 0 {
        return Err(ContractError::InvalidField {
            field: "exit_code",
            reason: "stop envelope did not succeed",
        });
    }
    let raw = envelope.data.ok_or(ContractError::MissingData("data"))?;

    if raw.schema != STOP_SCHEMA_V1 {
        return Err(ContractError::UnsupportedSchema {
            expected: STOP_SCHEMA_V1,
            actual: raw.schema,
        });
    }
    if !raw.acknowledged {
        return Err(ContractError::InvalidField {
            field: "data.acknowledged",
            reason: "stop reply must have acknowledged=true",
        });
    }
    let stop_id = validate_nonempty(raw.stop_id, "data.stop_id")?;
    let session_ref = validate_optional_nonempty(raw.session_ref, "data.session_ref")?;
    let operation_id = validate_optional_nonempty(raw.operation_id, "data.operation_id")?;
    let revoked_tokens = validate_vec_nonempty(raw.revoked_tokens, "data.revoked_tokens[]")?;
    let settlement = StopSettlement::parse(&raw.settlement)?;
    if !revoked_tokens.is_empty() && settlement == StopSettlement::NoActiveCommand {
        return Err(ContractError::InvalidField {
            field: "data.settlement",
            reason: "revoked_tokens cannot pair with settlement=no_active_command",
        });
    }

    Ok(StopAck {
        schema: raw.schema,
        acknowledged: raw.acknowledged,
        stop_id,
        session_ref,
        operation_id,
        revoked_tokens,
        settlement,
    })
}

/// Decode `footwork --json take begin` or `take end`.
pub fn decode_take_boundary(bytes: &[u8]) -> Result<TakeBoundary, ContractError> {
    let envelope = decode_envelope::<RawTakeBoundary>(bytes)?;
    if envelope.exit_code != 0 {
        return Err(ContractError::InvalidField {
            field: "exit_code",
            reason: "take boundary envelope did not succeed",
        });
    }
    let raw = envelope.data.ok_or(ContractError::MissingData("data"))?;

    Ok(TakeBoundary {
        take: validate_nonempty(raw.take, "data.take")?,
        boundary: TakeBoundaryKind::parse(&raw.boundary)?,
        clock: validate_nonempty(raw.clock, "data.clock")?,
        ledger: validate_nonempty(raw.ledger, "data.ledger")?,
    })
}

/// Decode `footwork --json take export`.
pub fn decode_take_export(bytes: &[u8]) -> Result<TakeExportOutput, ContractError> {
    let envelope = decode_envelope::<RawTakeExport>(bytes)?;
    if envelope.exit_code != 0 {
        return Err(ContractError::InvalidField {
            field: "exit_code",
            reason: "take export envelope did not succeed",
        });
    }
    let raw = envelope.data.ok_or(ContractError::MissingData("data"))?;

    let output = validate_nonempty(raw.output, "data.output")?;
    let files = validate_vec_nonempty(raw.files, "data.files[]")?;
    let file_set: BTreeSet<&str> = files.iter().map(String::as_str).collect();
    let expected_set: BTreeSet<&str> = EXPECTED_EXPORT_FILES.into_iter().collect();
    if files.len() != EXPECTED_EXPORT_FILES.len() || file_set != expected_set {
        return Err(ContractError::InvalidField {
            field: "data.files",
            reason: "take export must list the exact four private export files",
        });
    }

    let JsonObjectOnly(binding) = raw.binding;
    if binding.schema != BINDING_SCHEMA_V1 {
        return Err(ContractError::UnsupportedSchema {
            expected: BINDING_SCHEMA_V1,
            actual: binding.schema,
        });
    }
    if binding.window_id <= 0 {
        return Err(ContractError::InvalidField {
            field: "data.binding.window_id",
            reason: "window_id must be positive",
        });
    }
    validate_rect(&binding.window, "data.binding.window")?;
    validate_rect(&binding.content, "data.binding.content")?;

    let binding = TakeBindingSummary {
        schema: binding.schema,
        take: validate_nonempty(binding.take, "data.binding.take")?,
        clock: validate_nonempty(binding.clock, "data.binding.clock")?,
        window_id: binding.window_id,
        window: binding.window,
        content: binding.content,
        media_sha256: validate_sha256(binding.media_sha256, "data.binding.media_sha256")?,
        capture_sha256: validate_sha256(binding.capture_sha256, "data.binding.capture_sha256")?,
        frames_sha256: validate_sha256(binding.frames_sha256, "data.binding.frames_sha256")?,
        session_sha256: validate_sha256(binding.session_sha256, "data.binding.session_sha256")?,
        gestures_sha256: validate_sha256(binding.gestures_sha256, "data.binding.gestures_sha256")?,
        events_sha256: validate_sha256(binding.events_sha256, "data.binding.events_sha256")?,
    };

    Ok(TakeExportOutput {
        output,
        files,
        binding,
    })
}

/// Decode `footwork --json start`.
pub fn decode_start_session(bytes: &[u8]) -> Result<StartSessionOutput, ContractError> {
    let envelope = decode_envelope::<RawStartSession>(bytes)?;
    if envelope.exit_code != 0 {
        return Err(ContractError::InvalidField {
            field: "exit_code",
            reason: "start session envelope did not succeed",
        });
    }
    let raw = envelope.data.ok_or(ContractError::MissingData("data"))?;

    let session = validate_nonempty(raw.session, "data.session")?;
    let mode = validate_nonempty(raw.mode, "data.mode")?;
    let app = validate_nonempty(raw.app, "data.app")?;
    let posture = validate_nonempty(raw.posture, "data.posture")?;
    let snapshot_id = validate_optional_nonempty(raw.snapshot_id, "data.snapshot_id")?;
    let coordination_token =
        validate_optional_nonempty(raw.coordination_token, "data.coordination_token")?;
    let filmed = match raw.filmed {
        None => None,
        Some(JsonObjectOnly(f)) => Some(FilmedStatus {
            profile: validate_optional_nonempty(f.profile, "data.filmed.profile")?,
            take_ended: validate_optional_nonempty(f.take_ended, "data.filmed.take_ended")?,
        }),
    };
    let take = validate_optional_nonempty(raw.take, "data.take")?;
    let authority = validate_optional_nonempty(raw.authority, "data.authority")?;
    let session_id = validate_optional_nonempty(raw.session_id, "data.session_id")?;
    let browser_tab = validate_optional_nonempty(raw.browser_tab, "data.browser_tab")?;

    Ok(StartSessionOutput {
        session,
        mode,
        app,
        pid: raw.pid,
        window_id: raw.window_id,
        posture,
        step: raw.step,
        snapshot_id,
        title: raw.title,
        url: raw.url,
        elements_count: raw.elements_count,
        elements_complete: raw.elements_complete,
        coordination_token,
        filmed,
        take,
        authority,
        session_id,
        browser_tab,
    })
}

/// Decode `footwork --json done`.
pub fn decode_done(bytes: &[u8]) -> Result<DoneOutput, ContractError> {
    let envelope = decode_envelope::<RawDone>(bytes)?;
    if envelope.exit_code != 0 {
        return Err(ContractError::InvalidField {
            field: "exit_code",
            reason: "done envelope did not succeed",
        });
    }

    let Some(raw) = envelope.data else {
        return Ok(DoneOutput {
            closed: true,
            status: None,
            session: None,
            answer: None,
            band: None,
            judge_skipped: false,
            effect_verification: envelope.effect_verification,
            reason: None,
        });
    };

    let status = validate_optional_nonempty(raw.status, "data.status")?;
    let session = validate_optional_nonempty(raw.session, "data.session")?;
    let band = validate_optional_nonempty(raw.band, "data.band")?;
    let judge_skipped = raw.judge_skipped.unwrap_or(false);
    let effect_verification = match raw.effect_verification {
        Some(ev) => {
            if ev != EFFECT_VERIFICATION_NOT_ASSERTED {
                return Err(ContractError::InvalidField {
                    field: "data.effect_verification",
                    reason: "done data.effect_verification must be not_asserted",
                });
            }
            ev
        }
        None => envelope.effect_verification,
    };

    if band.as_deref() == Some("refuse") {
        return Err(ContractError::InvalidField {
            field: "data.band",
            reason: "successful done envelope cannot report band=refuse",
        });
    }
    if judge_skipped && band.as_deref() == Some("accept") {
        return Err(ContractError::InvalidField {
            field: "data.band",
            reason: "judge_skipped done cannot claim band=accept",
        });
    }

    Ok(DoneOutput {
        closed: true,
        status,
        session,
        answer: raw.answer,
        band,
        judge_skipped,
        effect_verification,
        reason: raw.reason,
    })
}

/// Decode `footwork --json take verify` (`footwork.proof_verdict/1`).
///
/// Accepts both valid (`exit_code == 0`, `valid == true`) and invalid proof
/// (`exit_code == 4`, `valid == false`) envelopes while rejecting forged
/// `structural_only == false` or contradictory exit/verdict pairs.
pub fn decode_proof_verdict(bytes: &[u8]) -> Result<ProofVerdict, ContractError> {
    let envelope = decode_envelope::<RawProofVerdict>(bytes)?;
    let raw = envelope.data.ok_or(ContractError::MissingData("data"))?;

    if raw.schema != PROOF_VERDICT_SCHEMA_V1 {
        return Err(ContractError::UnsupportedSchema {
            expected: PROOF_VERDICT_SCHEMA_V1,
            actual: raw.schema,
        });
    }
    if !raw.structural_only {
        return Err(ContractError::InvalidField {
            field: "data.structural_only",
            reason: "proof verdict must always report structural_only=true",
        });
    }

    let backend = validate_optional_nonempty(raw.backend, "data.backend")?;
    let error_kind = validate_optional_nonempty(raw.error_kind, "data.error_kind")?;
    let take_id = validate_optional_nonempty(raw.take_id, "data.take_id")?;
    let clock = validate_optional_nonempty(raw.clock, "data.clock")?;

    if raw.valid {
        if envelope.exit_code != 0 {
            return Err(ContractError::InvalidField {
                field: "data.valid",
                reason: "valid=true proof verdict requires exit_code=0",
            });
        }
        if error_kind.is_some() {
            return Err(ContractError::InvalidField {
                field: "data.error_kind",
                reason: "valid=true proof verdict cannot carry error_kind",
            });
        }
    } else {
        if envelope.exit_code != 4 {
            return Err(ContractError::InvalidField {
                field: "exit_code",
                reason: "valid=false proof verdict requires exit_code=4",
            });
        }
        if error_kind.is_none() {
            return Err(ContractError::MissingData("data.error_kind"));
        }
    }

    if let Some(window_id) = raw.window_id
        && window_id <= 0
    {
        return Err(ContractError::InvalidField {
            field: "data.window_id",
            reason: "window_id must be positive",
        });
    }
    if let (Some(start), Some(end)) = (raw.take_start_ns, raw.take_end_ns)
        && end < start
    {
        return Err(ContractError::InvalidField {
            field: "data.take_end_ns",
            reason: "take_end_ns cannot precede take_start_ns",
        });
    }

    let hashes = match raw.hashes {
        None => None,
        Some(JsonObjectOnly(h)) => Some(BindingHashes {
            media_sha256: validate_sha256(h.media_sha256, "data.hashes.media_sha256")?,
            capture_sha256: validate_sha256(h.capture_sha256, "data.hashes.capture_sha256")?,
            frames_sha256: validate_sha256(h.frames_sha256, "data.hashes.frames_sha256")?,
            session_sha256: validate_sha256(h.session_sha256, "data.hashes.session_sha256")?,
            gestures_sha256: validate_sha256(h.gestures_sha256, "data.hashes.gestures_sha256")?,
            events_sha256: validate_sha256(h.events_sha256, "data.hashes.events_sha256")?,
        }),
    };

    Ok(ProofVerdict {
        schema: raw.schema,
        valid: raw.valid,
        structural_only: raw.structural_only,
        backend,
        error_kind,
        take_id,
        clock,
        window_id: raw.window_id,
        take_start_ns: raw.take_start_ns,
        take_end_ns: raw.take_end_ns,
        action_count: raw.action_count,
        interrupted_action_count: raw.interrupted_action_count,
        gesture_count: raw.gesture_count,
        unassessed_gesture_count: raw.unassessed_gesture_count,
        session_line_count: raw.session_line_count,
        event_line_count: raw.event_line_count,
        external_recorder_verified: raw.external_recorder_verified,
        hashes,
    })
}

fn validate_rect(rect: &[f64; 4], field: &'static str) -> Result<(), ContractError> {
    if !rect.iter().all(|v| v.is_finite()) || rect[2] <= 0.0 || rect[3] <= 0.0 {
        return Err(ContractError::InvalidField {
            field,
            reason: "rectangle must contain finite coordinates with positive width and height",
        });
    }
    Ok(())
}

fn validate_sha256(hex: String, field: &'static str) -> Result<String, ContractError> {
    if hex.len() != 64 || !hex.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f')) {
        return Err(ContractError::InvalidField {
            field,
            reason: "must be a 64-character lowercase hexadecimal SHA-256 digest",
        });
    }
    Ok(hex)
}

#[derive(Deserialize)]
struct RawSessionStatus {
    #[serde(default)]
    authority: Option<String>,
    #[serde(default)]
    session_id: Option<String>,
    #[serde(default)]
    operations: Option<Vec<JsonObjectOnly<RawDurableOperation>>>,
    #[serde(default)]
    domain_unresolved: Option<Vec<JsonObjectOnly<RawDurableOperation>>>,
    #[serde(default)]
    session: Option<String>,
    #[serde(default)]
    status: Option<String>,
    #[serde(default)]
    mode: Option<String>,
    #[serde(default)]
    app: Option<String>,
    #[serde(default)]
    pid: Option<i64>,
    #[serde(default)]
    window_id: Option<i64>,
    #[serde(default)]
    posture: Option<String>,
    #[serde(default)]
    step: Option<u64>,
    #[serde(default)]
    task: Option<String>,
    #[serde(default)]
    requirements: Option<Vec<String>>,
    #[serde(default)]
    snapshot_id: Option<String>,
    #[serde(default)]
    coordination_token: Option<String>,
    #[serde(default)]
    filmed: Option<JsonObjectOnly<RawFilmedStatus>>,
    #[serde(default)]
    memory: Option<Vec<String>>,
    #[serde(default)]
    pending: Option<JsonObjectOnly<RawPendingOperation>>,
}

#[derive(Deserialize)]
struct RawFilmedStatus {
    #[serde(default)]
    profile: Option<String>,
    #[serde(default)]
    take_ended: Option<String>,
}

#[derive(Deserialize)]
struct RawPendingOperation {
    #[serde(default)]
    redacted: bool,
    #[serde(default)]
    op: Option<String>,
    #[serde(default)]
    line: Option<String>,
    #[serde(default)]
    dispatched: Option<bool>,
    #[serde(default)]
    driver_effect: Option<String>,
    #[serde(default)]
    error: Option<String>,
    #[serde(default)]
    code: Option<String>,
    #[serde(default)]
    partial: bool,
    #[serde(default)]
    release_status: Option<String>,
    #[serde(default)]
    release_uncertain: bool,
    #[serde(default)]
    operation_id: Option<String>,
    #[serde(default)]
    action_id: Option<String>,
    #[serde(default)]
    observation: Option<String>,
    #[serde(default)]
    mutation_class: Option<String>,
    #[serde(default)]
    step: Option<u64>,
}

#[derive(Deserialize)]
struct RawDurableOperation {
    operation_id: String,
    #[serde(default)]
    client_token: Option<String>,
    state: String,
    #[serde(default)]
    disposition: Option<String>,
    #[serde(default)]
    phase: Option<String>,
    #[serde(default)]
    reservation: Option<String>,
    #[serde(default)]
    projection: Option<JsonObjectOnly<RawDurableProjection>>,
    #[serde(default)]
    error: Option<String>,
    #[serde(default)]
    protocol: Option<String>,
}

#[derive(Deserialize)]
struct RawDurableProjection {
    #[serde(default)]
    op: Option<String>,
    #[serde(default)]
    dispatched: Option<bool>,
    #[serde(default)]
    driver_effect: Option<String>,
    #[serde(default)]
    operation_id: Option<String>,
    #[serde(default)]
    action_id: Option<String>,
    #[serde(default)]
    take_id: Option<String>,
    #[serde(default)]
    observation: Option<String>,
    #[serde(default)]
    error: Option<String>,
}

#[derive(Deserialize)]
struct RawControlStatus {
    requests: Vec<JsonObjectOnly<RawControlRequest>>,
    reservations: Vec<JsonObjectOnly<RawControlReservation>>,
}

#[derive(Deserialize)]
struct RawControlRequest {
    #[serde(default)]
    seq: Option<i64>,
    token: String,
    owner: String,
    desktop: String,
    resources: Vec<String>,
    state: String,
    #[serde(default)]
    reservation: String,
    pid: i64,
    #[serde(default)]
    inherited: bool,
}

#[derive(Deserialize)]
struct RawControlReservation {
    token: String,
    owner: String,
    desktop: String,
    resources: Vec<String>,
    state: String,
    #[serde(default)]
    owner_pid: Option<i64>,
    #[serde(default)]
    creator_alive: Option<bool>,
    #[serde(default)]
    owner_alive: Option<bool>,
}

#[derive(Deserialize)]
struct RawStopAck {
    schema: String,
    acknowledged: bool,
    stop_id: String,
    #[serde(default)]
    session_ref: Option<String>,
    #[serde(default)]
    operation_id: Option<String>,
    #[serde(default)]
    revoked_tokens: Vec<String>,
    settlement: String,
}

#[derive(Deserialize)]
struct RawTakeBoundary {
    take: String,
    boundary: String,
    clock: String,
    ledger: String,
}

#[derive(Deserialize)]
struct RawTakeExport {
    output: String,
    files: Vec<String>,
    binding: JsonObjectOnly<RawTakeBinding>,
}

#[derive(Deserialize)]
struct RawTakeBinding {
    schema: String,
    take: String,
    clock: String,
    window_id: i64,
    window: [f64; 4],
    content: [f64; 4],
    media_sha256: String,
    capture_sha256: String,
    frames_sha256: String,
    session_sha256: String,
    gestures_sha256: String,
    events_sha256: String,
}

#[derive(Deserialize)]
struct RawStartSession {
    session: String,
    mode: String,
    app: String,
    #[serde(default)]
    pid: Option<i64>,
    #[serde(default)]
    window_id: Option<i64>,
    posture: String,
    #[serde(default)]
    step: u64,
    #[serde(default)]
    snapshot_id: Option<String>,
    #[serde(default)]
    title: Option<String>,
    #[serde(default)]
    url: Option<String>,
    #[serde(default)]
    elements_count: Option<u64>,
    #[serde(default)]
    elements_complete: Option<bool>,
    #[serde(default)]
    coordination_token: Option<String>,
    #[serde(default)]
    filmed: Option<JsonObjectOnly<RawFilmedStatus>>,
    #[serde(default)]
    take: Option<String>,
    #[serde(default)]
    authority: Option<String>,
    #[serde(default)]
    session_id: Option<String>,
    #[serde(default)]
    browser_tab: Option<String>,
}

#[derive(Deserialize)]
struct RawDone {
    #[serde(default)]
    status: Option<String>,
    #[serde(default)]
    session: Option<String>,
    #[serde(default)]
    answer: Option<String>,
    #[serde(default)]
    band: Option<String>,
    #[serde(default)]
    judge_skipped: Option<bool>,
    #[serde(default)]
    effect_verification: Option<String>,
    #[serde(default)]
    reason: Option<String>,
}

#[derive(Deserialize)]
struct RawProofHashes {
    media_sha256: String,
    capture_sha256: String,
    frames_sha256: String,
    session_sha256: String,
    gestures_sha256: String,
    events_sha256: String,
}

#[derive(Deserialize)]
struct RawProofVerdict {
    schema: String,
    valid: bool,
    structural_only: bool,
    #[serde(default)]
    backend: Option<String>,
    #[serde(default)]
    error_kind: Option<String>,
    #[serde(default)]
    take_id: Option<String>,
    #[serde(default)]
    clock: Option<String>,
    #[serde(default)]
    window_id: Option<i64>,
    #[serde(default)]
    take_start_ns: Option<i64>,
    #[serde(default)]
    take_end_ns: Option<i64>,
    #[serde(default)]
    action_count: Option<u64>,
    #[serde(default)]
    interrupted_action_count: Option<u64>,
    #[serde(default)]
    gesture_count: Option<u64>,
    #[serde(default)]
    unassessed_gesture_count: Option<u64>,
    #[serde(default)]
    session_line_count: Option<u64>,
    #[serde(default)]
    event_line_count: Option<u64>,
    #[serde(default)]
    external_recorder_verified: Option<bool>,
    #[serde(default)]
    hashes: Option<JsonObjectOnly<RawProofHashes>>,
}
