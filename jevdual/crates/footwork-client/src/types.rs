use std::path::PathBuf;

use footwork_contracts::{ActionResult, Phase, PreflightBlocker, PreflightReport};

use crate::error::ClientError;
use crate::runner::has_nul_os;

const VALID_WAIT_CONDITIONS: [&str; 8] = [
    "appeared", "unique", "visible", "enabled", "stable", "focused", "changed", "result",
];

/// Opaque session binding passed to `FootworkClient::attach`.
///
/// The client never reads `session.json` or `authority.sqlite` from `session_dir`;
/// all state inspection and locking stay with the installed Footwork CLI.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SessionBinding {
    pub session_dir: PathBuf,
    pub durable: bool,
    pub expected_session_ref: Option<String>,
}

impl SessionBinding {
    #[must_use]
    pub fn ordinary(session_dir: impl Into<PathBuf>) -> Self {
        Self {
            session_dir: session_dir.into(),
            durable: false,
            expected_session_ref: None,
        }
    }

    #[must_use]
    pub fn durable(session_dir: impl Into<PathBuf>) -> Self {
        Self {
            session_dir: session_dir.into(),
            durable: true,
            expected_session_ref: None,
        }
    }

    #[must_use]
    pub fn with_expected_session_ref(mut self, session_ref: impl Into<String>) -> Self {
        self.expected_session_ref = Some(session_ref.into());
        self
    }

    pub(crate) fn validate(&self) -> Result<(), ClientError> {
        if self.session_dir.as_os_str().is_empty() || has_nul_os(self.session_dir.as_os_str()) {
            return Err(ClientError::InvalidRequest(
                "session_dir must be non-empty without NUL bytes",
            ));
        }
        if let Some(expected) = &self.expected_session_ref
            && (expected.trim().is_empty() || expected.contains('\0'))
        {
            return Err(ClientError::InvalidRequest(
                "expected_session_ref must be non-empty without NUL bytes",
            ));
        }
        Ok(())
    }
}

/// Optional flags for `SessionHandle::observe_with`.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct ObserveOptions {
    pub no_screenshot: bool,
    pub menu_bar: bool,
    pub text_chars: Option<usize>,
}

/// Typed result of `SessionHandle::preflight`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum PreflightOutcome {
    Ready(PreflightReport),
    Blocked(PreflightReport),
}

impl PreflightOutcome {
    #[must_use]
    pub const fn report(&self) -> &PreflightReport {
        match self {
            Self::Ready(report) | Self::Blocked(report) => report,
        }
    }

    #[must_use]
    pub const fn is_ready(&self) -> bool {
        matches!(self, Self::Ready(_))
    }

    #[must_use]
    pub fn first_blocker(&self) -> Option<&PreflightBlocker> {
        self.report().first_blocker.as_ref()
    }
}

/// Query options for `SessionHandle::status` and `SessionHandle::reconcile`.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct StatusQuery {
    pub operation_id: Option<String>,
    pub reconcile: bool,
}

impl StatusQuery {
    #[must_use]
    pub fn for_operation(operation_id: impl Into<String>) -> Self {
        Self {
            operation_id: Some(operation_id.into()),
            reconcile: false,
        }
    }

    #[must_use]
    pub const fn with_reconcile(mut self, reconcile: bool) -> Self {
        self.reconcile = reconcile;
        self
    }
}

/// Target selector for a guarded click request.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ClickTarget {
    ElementId(i64),
    Label(String),
}

impl ClickTarget {
    pub(crate) fn to_cli_token(&self) -> String {
        match self {
            Self::ElementId(id) => id.to_string(),
            Self::Label(label) => {
                // Prevent purely numeric labels from being interpreted as numeric element IDs.
                let stripped = label.strip_prefix('-').unwrap_or(label.as_str());
                if !stripped.is_empty() && stripped.bytes().all(|b| b.is_ascii_digit()) {
                    format!("label:{label}")
                } else {
                    label.clone()
                }
            }
        }
    }
}

/// Optional post-click wait specification (`--until`, `--condition`, `--timeout`, `--hold-ms`).
#[derive(Debug, Clone, PartialEq)]
pub struct WaitUntil {
    pub label: String,
    pub condition: Option<String>,
    pub timeout_s: Option<f64>,
    pub hold_ms: Option<u32>,
}

impl WaitUntil {
    #[must_use]
    pub fn new(label: impl Into<String>) -> Self {
        Self {
            label: label.into(),
            condition: None,
            timeout_s: None,
            hold_ms: None,
        }
    }

    #[must_use]
    pub fn with_condition(mut self, condition: impl Into<String>) -> Self {
        self.condition = Some(condition.into());
        self
    }

    #[must_use]
    pub const fn with_timeout_s(mut self, timeout_s: f64) -> Self {
        self.timeout_s = Some(timeout_s);
        self
    }

    #[must_use]
    pub const fn with_hold_ms(mut self, hold_ms: u32) -> Self {
        self.hold_ms = Some(hold_ms);
        self
    }

    pub(crate) fn validate(&self) -> Result<(), ClientError> {
        if self.label.is_empty()
            || self.label.trim() != self.label
            || self.label.chars().count() > 80
            || self
                .label
                .chars()
                .any(|c| (c as u32) < 32 || (c as u32) == 127)
        {
            return Err(ClientError::InvalidRequest(
                "until label must be a trimmed non-empty string of at most 80 printable chars",
            ));
        }
        if let Some(cond) = &self.condition
            && !VALID_WAIT_CONDITIONS.contains(&cond.as_str())
        {
            return Err(ClientError::InvalidRequest("unsupported wait condition"));
        }
        if let Some(timeout_s) = self.timeout_s
            && (!timeout_s.is_finite() || !(0.1..=60.0).contains(&timeout_s))
        {
            return Err(ClientError::InvalidRequest(
                "wait timeout_s must be finite and between 0.1 and 60.0",
            ));
        }
        if let Some(hold_ms) = self.hold_ms
            && hold_ms > 10_000
        {
            return Err(ClientError::InvalidRequest(
                "wait hold_ms must be between 0 and 10000",
            ));
        }
        Ok(())
    }
}

impl From<&str> for WaitUntil {
    fn from(label: &str) -> Self {
        Self::new(label)
    }
}

impl From<String> for WaitUntil {
    fn from(label: String) -> Self {
        Self::new(label)
    }
}

/// Request payload for a single guarded click submission via `SessionHandle::submit_click`.
#[derive(Debug, Clone, PartialEq)]
pub struct ClickRequest {
    pub request_id: String,
    pub snapshot_id: String,
    pub target: ClickTarget,
    pub durable_token: Option<String>,
    pub no_judge: bool,
    pub settle_s: Option<f64>,
    pub until: Option<WaitUntil>,
    pub authorize: Vec<String>,
}

impl ClickRequest {
    #[must_use]
    pub fn new(
        request_id: impl Into<String>,
        snapshot_id: impl Into<String>,
        target: ClickTarget,
    ) -> Self {
        Self {
            request_id: request_id.into(),
            snapshot_id: snapshot_id.into(),
            target,
            durable_token: None,
            no_judge: false,
            settle_s: None,
            until: None,
            authorize: Vec::new(),
        }
    }

    pub(crate) fn validate(&self, durable_session: bool) -> Result<(), ClientError> {
        if self.request_id.trim().is_empty() || self.request_id.contains('\0') {
            return Err(ClientError::InvalidRequest(
                "request_id must be non-empty without NUL bytes",
            ));
        }
        if self.snapshot_id.trim().is_empty() || self.snapshot_id.contains('\0') {
            return Err(ClientError::InvalidRequest(
                "snapshot_id must be non-empty without NUL bytes",
            ));
        }
        if let ClickTarget::Label(label) = &self.target
            && (label.trim().is_empty() || label.contains('\0'))
        {
            return Err(ClientError::InvalidRequest(
                "click target label must be non-empty without NUL bytes",
            ));
        }
        if let Some(token) = &self.durable_token {
            if !durable_session {
                return Err(ClientError::InvalidRequest(
                    "durable_token is only permitted on durable sessions",
                ));
            }
            if token.trim().is_empty() || token.contains('\0') {
                return Err(ClientError::InvalidRequest(
                    "durable_token must be non-empty without NUL bytes",
                ));
            }
        }
        if let Some(settle_s) = self.settle_s
            && (!settle_s.is_finite() || settle_s < 0.0)
        {
            return Err(ClientError::InvalidRequest(
                "settle_s must be finite and non-negative",
            ));
        }
        if let Some(wait) = &self.until {
            wait.validate()?;
        }
        for label in &self.authorize {
            if label.trim().is_empty() || label.contains(',') || label.contains('\0') {
                return Err(ClientError::InvalidRequest(
                    "authorize labels must be non-empty without commas or NUL bytes",
                ));
            }
        }
        Ok(())
    }

    pub(crate) fn fingerprint(&self) -> RequestFingerprint {
        RequestFingerprint {
            snapshot_id: self.snapshot_id.clone(),
            target: self.target.clone(),
            durable_token: self.durable_token.clone(),
            no_judge: self.no_judge,
            settle_bits: self.settle_s.map(normalize_f64_bits),
            until: self.until.as_ref().map(|u| WaitUntilFingerprint {
                label: u.label.clone(),
                condition: u.condition.clone(),
                timeout_bits: u.timeout_s.map(normalize_f64_bits),
                hold_ms: u.hold_ms,
            }),
            authorize: self.authorize.clone(),
        }
    }
}

fn normalize_f64_bits(v: f64) -> u64 {
    if v == 0.0 {
        0.0f64.to_bits()
    } else {
        v.to_bits()
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub(crate) struct RequestFingerprint {
    snapshot_id: String,
    target: ClickTarget,
    durable_token: Option<String>,
    no_judge: bool,
    settle_bits: Option<u64>,
    until: Option<WaitUntilFingerprint>,
    authorize: Vec<String>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
struct WaitUntilFingerprint {
    label: String,
    condition: Option<String>,
    timeout_bits: Option<u64>,
    hold_ms: Option<u32>,
}

/// Typed outcome returned by `SessionHandle::submit_click`.
///
/// Structured refusals (`Phase::Refused`) and pending outcomes (`Phase::Pending`)
/// return `Ok(SubmitOutcome::Action(..))` even when the CLI exits non-zero.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SubmitOutcome {
    Action(ActionResult),
}

impl SubmitOutcome {
    #[must_use]
    pub const fn action(&self) -> &ActionResult {
        match self {
            Self::Action(action) => action,
        }
    }

    #[must_use]
    pub const fn phase(&self) -> Phase {
        self.action().phase()
    }

    #[must_use]
    pub const fn dispatched(&self) -> Option<bool> {
        self.action().dispatched()
    }

    #[must_use]
    pub const fn may_have_dispatched(&self) -> bool {
        self.action().may_have_dispatched()
    }

    #[must_use]
    pub fn operation_id(&self) -> Option<&str> {
        self.action().operation_id()
    }
}

/// Input paths for `SessionHandle::export_closed_take`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ExportTakeRequest {
    pub media: PathBuf,
    pub frames: PathBuf,
    pub capture: PathBuf,
    pub output: PathBuf,
}

impl ExportTakeRequest {
    pub(crate) fn validate(&self) -> Result<(), ClientError> {
        for path in [&self.media, &self.frames, &self.capture, &self.output] {
            if path.as_os_str().is_empty() || has_nul_os(path.as_os_str()) {
                return Err(ClientError::InvalidRequest(
                    "take export paths must be non-empty without NUL bytes",
                ));
            }
        }
        Ok(())
    }
}
