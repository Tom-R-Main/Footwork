use std::ffi::OsString;
use std::fmt;
use std::path::PathBuf;

use footwork_contracts::{
    ActionOp, ActionResult, ExternalRecorderFiles, Phase, PreflightBlocker, PreflightReport,
};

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

/// Target selector for element-targeted Footwork actions.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ActionTarget {
    ElementId(i64),
    Label(String),
}

/// Backwards-compatible alias for [`ActionTarget`].
pub type ClickTarget = ActionTarget;

impl ActionTarget {
    pub(crate) fn validate(&self, err_msg: &'static str) -> Result<(), ClientError> {
        if let Self::Label(label) = self
            && (label.trim().is_empty() || label.contains('\0'))
        {
            return Err(ClientError::InvalidRequest(err_msg));
        }
        Ok(())
    }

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

    pub(crate) fn to_scroll_target_token(&self) -> String {
        match self {
            Self::ElementId(id) => id.to_string(),
            Self::Label(label) => {
                if matches!(
                    label.to_ascii_lowercase().as_str(),
                    "up" | "down" | "left" | "right"
                ) {
                    format!("label:{label}")
                } else {
                    self.to_cli_token()
                }
            }
        }
    }
}

/// Scroll direction for `do scroll`.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum ScrollDirection {
    Up,
    Down,
    Left,
    Right,
}

impl ScrollDirection {
    #[must_use]
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Up => "up",
            Self::Down => "down",
            Self::Left => "left",
            Self::Right => "right",
        }
    }

    #[must_use]
    pub fn parse(raw: &str) -> Option<Self> {
        match raw.to_ascii_lowercase().as_str() {
            "up" => Some(Self::Up),
            "down" => Some(Self::Down),
            "left" => Some(Self::Left),
            "right" => Some(Self::Right),
            _ => None,
        }
    }
}

impl fmt::Display for ScrollDirection {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_str())
    }
}

/// Optional post-action wait specification (`--until`, `--condition`, `--timeout`, `--hold-ms`).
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

/// Operation-specific payload for [`ActionRequest`].
///
/// `Debug` redacts free-text and URL fields so typed secrets cannot leak into logs.
#[derive(Clone, PartialEq, Eq)]
pub enum ActionPayload {
    Click {
        target: ActionTarget,
    },
    Type {
        target: ActionTarget,
        text: String,
    },
    Append {
        target: ActionTarget,
        text: String,
    },
    Enter {
        target: ActionTarget,
    },
    Scroll {
        direction: Option<ScrollDirection>,
        target: Option<ActionTarget>,
    },
    Hover {
        target: ActionTarget,
    },
    Drag {
        source: ActionTarget,
        destination: ActionTarget,
    },
    Key {
        keys: Vec<String>,
    },
    Hotkey {
        keys: Vec<String>,
    },
    Menu {
        path: Vec<String>,
    },
    Navigate {
        url: String,
    },
}

impl fmt::Debug for ActionPayload {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Click { target } => f.debug_struct("Click").field("target", target).finish(),
            Self::Type { target, .. } => f
                .debug_struct("Type")
                .field("target", target)
                .field("text", &"[REDACTED]")
                .finish(),
            Self::Append { target, .. } => f
                .debug_struct("Append")
                .field("target", target)
                .field("text", &"[REDACTED]")
                .finish(),
            Self::Enter { target } => f.debug_struct("Enter").field("target", target).finish(),
            Self::Scroll { direction, target } => f
                .debug_struct("Scroll")
                .field("direction", direction)
                .field("target", target)
                .finish(),
            Self::Hover { target } => f.debug_struct("Hover").field("target", target).finish(),
            Self::Drag {
                source,
                destination,
            } => f
                .debug_struct("Drag")
                .field("source", source)
                .field("destination", destination)
                .finish(),
            Self::Key { keys } => f.debug_struct("Key").field("keys", keys).finish(),
            Self::Hotkey { keys } => f.debug_struct("Hotkey").field("keys", keys).finish(),
            Self::Menu { path } => f.debug_struct("Menu").field("path", path).finish(),
            Self::Navigate { .. } => f
                .debug_struct("Navigate")
                .field("url", &"[REDACTED]")
                .finish(),
        }
    }
}

impl ActionPayload {
    #[must_use]
    pub const fn op(&self) -> ActionOp {
        match self {
            Self::Click { .. } => ActionOp::Click,
            Self::Type { .. } => ActionOp::Type,
            Self::Append { .. } => ActionOp::Append,
            Self::Enter { .. } => ActionOp::Enter,
            Self::Scroll { .. } => ActionOp::Scroll,
            Self::Hover { .. } => ActionOp::Hover,
            Self::Drag { .. } => ActionOp::Drag,
            Self::Key { .. } => ActionOp::Key,
            Self::Hotkey { .. } => ActionOp::Hotkey,
            Self::Menu { .. } => ActionOp::Menu,
            Self::Navigate { .. } => ActionOp::Navigate,
        }
    }

    pub(crate) fn validate(&self) -> Result<(), ClientError> {
        match self {
            Self::Click { target } => {
                target.validate("click target label must be non-empty without NUL bytes")
            }
            Self::Type { target, text } => {
                target.validate("type target label must be non-empty without NUL bytes")?;
                if text.is_empty() || text.contains('\0') {
                    return Err(ClientError::InvalidRequest(
                        "type text must be non-empty without NUL bytes",
                    ));
                }
                Ok(())
            }
            Self::Append { target, text } => {
                target.validate("append target label must be non-empty without NUL bytes")?;
                if text.is_empty() || text.contains('\0') {
                    return Err(ClientError::InvalidRequest(
                        "append text must be non-empty without NUL bytes",
                    ));
                }
                Ok(())
            }
            Self::Enter { target } => {
                target.validate("enter target label must be non-empty without NUL bytes")
            }
            Self::Scroll { direction, target } => {
                if direction.is_none() && target.is_none() {
                    return Err(ClientError::InvalidRequest(
                        "scroll requires a direction, a target, or both",
                    ));
                }
                if let Some(target) = target {
                    target.validate("scroll target label must be non-empty without NUL bytes")?;
                }
                Ok(())
            }
            Self::Hover { target } => {
                target.validate("hover target label must be non-empty without NUL bytes")
            }
            Self::Drag {
                source,
                destination,
            } => {
                source.validate("drag source label must be non-empty without NUL bytes")?;
                destination.validate("drag destination label must be non-empty without NUL bytes")
            }
            Self::Key { keys } => validate_key_tokens(keys, "key"),
            Self::Hotkey { keys } => validate_key_tokens(keys, "hotkey"),
            Self::Menu { path } => {
                if path.is_empty() {
                    return Err(ClientError::InvalidRequest(
                        "menu requires at least one non-empty path segment",
                    ));
                }
                for segment in path {
                    if segment.trim().is_empty() || segment.contains('>') || segment.contains('\0')
                    {
                        return Err(ClientError::InvalidRequest(
                            "menu segments must be non-empty without '>' or NUL bytes",
                        ));
                    }
                }
                Ok(())
            }
            Self::Navigate { url } => {
                if url.trim().is_empty()
                    || url.contains('\0')
                    || url.chars().any(char::is_whitespace)
                {
                    return Err(ClientError::InvalidRequest(
                        "navigate url must be non-empty without whitespace or NUL bytes",
                    ));
                }
                Ok(())
            }
        }
    }

    pub(crate) fn push_cli_words(&self, args: &mut Vec<OsString>) {
        args.push(OsString::from(self.op().as_str()));
        match self {
            Self::Click { target } | Self::Enter { target } | Self::Hover { target } => {
                args.push(OsString::from(target.to_cli_token()));
            }
            Self::Type { target, text } | Self::Append { target, text } => {
                args.push(OsString::from(target.to_cli_token()));
                args.push(OsString::from(text));
            }
            Self::Scroll { direction, target } => match (direction, target) {
                (Some(dir), None) => {
                    args.push(OsString::from(dir.as_str()));
                }
                (Some(dir), Some(target)) => {
                    args.push(OsString::from(dir.as_str()));
                    args.push(OsString::from(target.to_cli_token()));
                }
                (None, Some(target)) => {
                    args.push(OsString::from(target.to_scroll_target_token()));
                }
                (None, None) => {}
            },
            Self::Drag {
                source,
                destination,
            } => {
                args.push(OsString::from(source.to_cli_token()));
                args.push(OsString::from(destination.to_cli_token()));
            }
            Self::Key { keys } | Self::Hotkey { keys } => {
                for key in keys {
                    args.push(OsString::from(key));
                }
            }
            Self::Menu { path } => {
                let joined = path
                    .iter()
                    .map(|segment| segment.trim())
                    .collect::<Vec<_>>()
                    .join(" > ");
                args.push(OsString::from(joined));
            }
            Self::Navigate { url } => {
                args.push(OsString::from(url));
            }
        }
    }
}

fn validate_key_tokens(keys: &[String], _kind: &'static str) -> Result<(), ClientError> {
    if keys.is_empty() {
        return Err(ClientError::InvalidRequest(
            "key/hotkey requires at least one key token",
        ));
    }
    for key in keys {
        if key.trim().is_empty() || key.contains('\0') || key.chars().any(char::is_whitespace) {
            return Err(ClientError::InvalidRequest(
                "key tokens must be non-empty without whitespace or NUL bytes",
            ));
        }
    }
    Ok(())
}

/// Request payload for any guarded `do <op>` submission via [`crate::SessionHandle::submit`].
#[derive(Debug, Clone, PartialEq)]
pub struct ActionRequest {
    pub request_id: String,
    pub snapshot_id: String,
    pub payload: ActionPayload,
    pub durable_token: Option<String>,
    pub no_judge: bool,
    pub settle_s: Option<f64>,
    pub until: Option<WaitUntil>,
    pub authorize: Vec<String>,
    pub once_only: bool,
}

impl ActionRequest {
    #[must_use]
    pub fn new(
        request_id: impl Into<String>,
        snapshot_id: impl Into<String>,
        payload: ActionPayload,
    ) -> Self {
        Self {
            request_id: request_id.into(),
            snapshot_id: snapshot_id.into(),
            payload,
            durable_token: None,
            no_judge: false,
            settle_s: None,
            until: None,
            authorize: Vec::new(),
            once_only: false,
        }
    }

    #[must_use]
    pub fn click(
        request_id: impl Into<String>,
        snapshot_id: impl Into<String>,
        target: ActionTarget,
    ) -> Self {
        Self::new(request_id, snapshot_id, ActionPayload::Click { target })
    }

    #[must_use]
    pub fn type_text(
        request_id: impl Into<String>,
        snapshot_id: impl Into<String>,
        target: ActionTarget,
        text: impl Into<String>,
    ) -> Self {
        Self::new(
            request_id,
            snapshot_id,
            ActionPayload::Type {
                target,
                text: text.into(),
            },
        )
    }

    #[must_use]
    pub fn append_text(
        request_id: impl Into<String>,
        snapshot_id: impl Into<String>,
        target: ActionTarget,
        text: impl Into<String>,
    ) -> Self {
        Self::new(
            request_id,
            snapshot_id,
            ActionPayload::Append {
                target,
                text: text.into(),
            },
        )
    }

    #[must_use]
    pub fn enter(
        request_id: impl Into<String>,
        snapshot_id: impl Into<String>,
        target: ActionTarget,
    ) -> Self {
        Self::new(request_id, snapshot_id, ActionPayload::Enter { target })
    }

    #[must_use]
    pub fn scroll(
        request_id: impl Into<String>,
        snapshot_id: impl Into<String>,
        direction: Option<ScrollDirection>,
        target: Option<ActionTarget>,
    ) -> Self {
        Self::new(
            request_id,
            snapshot_id,
            ActionPayload::Scroll { direction, target },
        )
    }

    #[must_use]
    pub fn scroll_direction(
        request_id: impl Into<String>,
        snapshot_id: impl Into<String>,
        direction: ScrollDirection,
    ) -> Self {
        Self::scroll(request_id, snapshot_id, Some(direction), None)
    }

    #[must_use]
    pub fn scroll_target(
        request_id: impl Into<String>,
        snapshot_id: impl Into<String>,
        target: ActionTarget,
    ) -> Self {
        Self::scroll(request_id, snapshot_id, None, Some(target))
    }

    #[must_use]
    pub fn hover(
        request_id: impl Into<String>,
        snapshot_id: impl Into<String>,
        target: ActionTarget,
    ) -> Self {
        Self::new(request_id, snapshot_id, ActionPayload::Hover { target })
    }

    #[must_use]
    pub fn drag(
        request_id: impl Into<String>,
        snapshot_id: impl Into<String>,
        source: ActionTarget,
        destination: ActionTarget,
    ) -> Self {
        Self::new(
            request_id,
            snapshot_id,
            ActionPayload::Drag {
                source,
                destination,
            },
        )
    }

    #[must_use]
    pub fn key<I, S>(request_id: impl Into<String>, snapshot_id: impl Into<String>, keys: I) -> Self
    where
        I: IntoIterator<Item = S>,
        S: Into<String>,
    {
        Self::new(
            request_id,
            snapshot_id,
            ActionPayload::Key {
                keys: keys.into_iter().map(Into::into).collect(),
            },
        )
    }

    #[must_use]
    pub fn hotkey<I, S>(
        request_id: impl Into<String>,
        snapshot_id: impl Into<String>,
        keys: I,
    ) -> Self
    where
        I: IntoIterator<Item = S>,
        S: Into<String>,
    {
        Self::new(
            request_id,
            snapshot_id,
            ActionPayload::Hotkey {
                keys: keys.into_iter().map(Into::into).collect(),
            },
        )
    }

    #[must_use]
    pub fn menu<I, S>(
        request_id: impl Into<String>,
        snapshot_id: impl Into<String>,
        path: I,
    ) -> Self
    where
        I: IntoIterator<Item = S>,
        S: Into<String>,
    {
        Self::new(
            request_id,
            snapshot_id,
            ActionPayload::Menu {
                path: path.into_iter().map(Into::into).collect(),
            },
        )
    }

    #[must_use]
    pub fn navigate(
        request_id: impl Into<String>,
        snapshot_id: impl Into<String>,
        url: impl Into<String>,
    ) -> Self {
        Self::new(
            request_id,
            snapshot_id,
            ActionPayload::Navigate { url: url.into() },
        )
    }

    #[must_use]
    pub fn with_durable_token(mut self, token: impl Into<String>) -> Self {
        self.durable_token = Some(token.into());
        self
    }

    #[must_use]
    pub const fn with_no_judge(mut self, no_judge: bool) -> Self {
        self.no_judge = no_judge;
        self
    }

    #[must_use]
    pub const fn with_settle_s(mut self, settle_s: f64) -> Self {
        self.settle_s = Some(settle_s);
        self
    }

    #[must_use]
    pub fn with_until(mut self, until: WaitUntil) -> Self {
        self.until = Some(until);
        self
    }

    #[must_use]
    pub fn with_authorize<I, S>(mut self, labels: I) -> Self
    where
        I: IntoIterator<Item = S>,
        S: Into<String>,
    {
        self.authorize = labels.into_iter().map(Into::into).collect();
        self
    }

    #[must_use]
    pub const fn with_once_only(mut self, once_only: bool) -> Self {
        self.once_only = once_only;
        self
    }

    #[must_use]
    pub const fn op(&self) -> ActionOp {
        self.payload.op()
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
        self.payload.validate()?;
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
            payload: self.payload.clone(),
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
            once_only: self.once_only,
        }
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
}

impl From<ClickRequest> for ActionRequest {
    fn from(req: ClickRequest) -> Self {
        Self {
            request_id: req.request_id,
            snapshot_id: req.snapshot_id,
            payload: ActionPayload::Click { target: req.target },
            durable_token: req.durable_token,
            no_judge: req.no_judge,
            settle_s: req.settle_s,
            until: req.until,
            authorize: req.authorize,
            once_only: false,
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
    payload: ActionPayload,
    durable_token: Option<String>,
    no_judge: bool,
    settle_bits: Option<u64>,
    until: Option<WaitUntilFingerprint>,
    authorize: Vec<String>,
    once_only: bool,
}

#[derive(Debug, Clone, PartialEq, Eq)]
struct WaitUntilFingerprint {
    label: String,
    condition: Option<String>,
    timeout_bits: Option<u64>,
    hold_ms: Option<u32>,
}

/// Typed outcome returned by `SessionHandle::submit` and `SessionHandle::submit_*`.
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

/// Execution posture passed to `footwork start --mode`.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum StartMode {
    BackgroundOnly,
    ForegroundPermitted,
    ExclusiveDesktop,
}

impl StartMode {
    #[must_use]
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::BackgroundOnly => "background_only",
            Self::ForegroundPermitted => "foreground_permitted",
            Self::ExclusiveDesktop => "exclusive_desktop",
        }
    }

    #[must_use]
    pub fn parse(raw: &str) -> Option<Self> {
        match raw {
            "background_only" => Some(Self::BackgroundOnly),
            "foreground_permitted" => Some(Self::ForegroundPermitted),
            "exclusive_desktop" => Some(Self::ExclusiveDesktop),
            _ => None,
        }
    }
}

impl fmt::Display for StartMode {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_str())
    }
}

/// Target route for `footwork start` (native desktop app or Footwork-owned browser).
#[derive(Clone, PartialEq, Eq)]
pub enum StartTarget {
    App(String),
    Browser { url: Option<String> },
}

impl fmt::Debug for StartTarget {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::App(app) => f.debug_tuple("App").field(app).finish(),
            Self::Browser { url } => f
                .debug_struct("Browser")
                .field("url", &url.as_ref().map(|_| "[REDACTED]"))
                .finish(),
        }
    }
}

/// Request payload for `FootworkClient::start_session`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct StartSessionRequest {
    pub task: String,
    pub target: StartTarget,
    pub session_dir: PathBuf,
    pub pid: Option<u32>,
    pub window: Option<String>,
    pub window_id: Option<i64>,
    pub mode: Option<StartMode>,
    pub authority: Option<PathBuf>,
    pub filmed: bool,
    pub performance_profile: Option<String>,
    pub timeline: bool,
    pub require: Option<String>,
    pub authorize: Vec<String>,
    pub answer: bool,
}

impl StartSessionRequest {
    /// Start a native app session.
    #[must_use]
    pub fn app(
        task: impl Into<String>,
        app: impl Into<String>,
        session_dir: impl Into<PathBuf>,
    ) -> Self {
        Self {
            task: task.into(),
            target: StartTarget::App(app.into()),
            session_dir: session_dir.into(),
            pid: None,
            window: None,
            window_id: None,
            mode: None,
            authority: None,
            filmed: false,
            performance_profile: None,
            timeline: false,
            require: None,
            authorize: Vec::new(),
            answer: false,
        }
    }

    /// Start a Footwork-owned browser session (`--browser`).
    #[must_use]
    pub fn browser(task: impl Into<String>, session_dir: impl Into<PathBuf>) -> Self {
        Self {
            task: task.into(),
            target: StartTarget::Browser { url: None },
            session_dir: session_dir.into(),
            pid: None,
            window: None,
            window_id: None,
            mode: None,
            authority: None,
            filmed: false,
            performance_profile: None,
            timeline: false,
            require: None,
            authorize: Vec::new(),
            answer: false,
        }
    }

    #[must_use]
    pub fn with_url(mut self, url: impl Into<String>) -> Self {
        self.target = StartTarget::Browser {
            url: Some(url.into()),
        };
        self
    }

    #[must_use]
    pub const fn with_pid(mut self, pid: u32) -> Self {
        self.pid = Some(pid);
        self
    }

    #[must_use]
    pub fn with_window(mut self, window: impl Into<String>) -> Self {
        self.window = Some(window.into());
        self
    }

    #[must_use]
    pub const fn with_window_id(mut self, window_id: i64) -> Self {
        self.window_id = Some(window_id);
        self
    }

    #[must_use]
    pub const fn with_mode(mut self, mode: StartMode) -> Self {
        self.mode = Some(mode);
        self
    }

    #[must_use]
    pub fn with_authority(mut self, authority: impl Into<PathBuf>) -> Self {
        self.authority = Some(authority.into());
        self
    }

    #[must_use]
    pub const fn with_filmed(mut self, filmed: bool) -> Self {
        self.filmed = filmed;
        self
    }

    #[must_use]
    pub fn with_performance_profile(mut self, profile: impl Into<String>) -> Self {
        self.performance_profile = Some(profile.into());
        self
    }

    #[must_use]
    pub const fn with_timeline(mut self, timeline: bool) -> Self {
        self.timeline = timeline;
        self
    }

    #[must_use]
    pub fn with_require(mut self, require: impl Into<String>) -> Self {
        self.require = Some(require.into());
        self
    }

    #[must_use]
    pub fn with_authorize<I, S>(mut self, labels: I) -> Self
    where
        I: IntoIterator<Item = S>,
        S: Into<String>,
    {
        self.authorize = labels.into_iter().map(Into::into).collect();
        self
    }

    #[must_use]
    pub const fn with_answer(mut self, answer: bool) -> Self {
        self.answer = answer;
        self
    }

    pub(crate) fn validate(&self) -> Result<(), ClientError> {
        if self.task.trim().is_empty() || self.task.contains('\0') {
            return Err(ClientError::InvalidRequest(
                "start task must be non-empty without NUL bytes",
            ));
        }
        if self.session_dir.as_os_str().is_empty() || has_nul_os(self.session_dir.as_os_str()) {
            return Err(ClientError::InvalidRequest(
                "session_dir must be non-empty without NUL bytes",
            ));
        }
        match &self.target {
            StartTarget::App(app) => {
                if app.trim().is_empty() || app.contains('\0') {
                    return Err(ClientError::InvalidRequest(
                        "start app name must be non-empty without NUL bytes",
                    ));
                }
            }
            StartTarget::Browser { url } => {
                if let Some(url) = url
                    && (url.trim().is_empty()
                        || url.contains('\0')
                        || url.chars().any(char::is_whitespace))
                {
                    return Err(ClientError::InvalidRequest(
                        "browser url must be non-empty without whitespace or NUL bytes",
                    ));
                }
                if self.pid.is_some() || self.window.is_some() || self.window_id.is_some() {
                    return Err(ClientError::InvalidRequest(
                        "browser start cannot combine with native pid/window selectors",
                    ));
                }
            }
        }
        if self.window.is_some() && self.window_id.is_some() {
            return Err(ClientError::InvalidRequest(
                "start --window and --window-id are mutually exclusive",
            ));
        }
        if let Some(pid) = self.pid
            && pid == 0
        {
            return Err(ClientError::InvalidRequest("start pid must be positive"));
        }
        if let Some(window) = &self.window
            && (window.trim().is_empty() || window.contains('\0'))
        {
            return Err(ClientError::InvalidRequest(
                "start window title must be non-empty without NUL bytes",
            ));
        }
        if let Some(wid) = self.window_id
            && wid <= 0
        {
            return Err(ClientError::InvalidRequest(
                "start window_id must be positive",
            ));
        }
        if let Some(authority) = &self.authority
            && (authority.as_os_str().is_empty() || has_nul_os(authority.as_os_str()))
        {
            return Err(ClientError::InvalidRequest(
                "authority path must be non-empty without NUL bytes",
            ));
        }
        if let Some(profile) = &self.performance_profile
            && (profile.trim().is_empty()
                || profile.contains('\0')
                || profile.chars().any(char::is_whitespace))
        {
            return Err(ClientError::InvalidRequest(
                "performance_profile must be non-empty without whitespace or NUL bytes",
            ));
        }
        if let Some(req) = &self.require
            && req.contains('\0')
        {
            return Err(ClientError::InvalidRequest(
                "require must not contain NUL bytes",
            ));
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
}

/// Request options for `SessionHandle::done`.
#[derive(Clone, Default, PartialEq, Eq)]
pub struct DoneRequest {
    pub answer: Option<String>,
    pub no_judge: bool,
    pub context_from: Vec<PathBuf>,
}

impl fmt::Debug for DoneRequest {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("DoneRequest")
            .field("answer", &self.answer.as_ref().map(|_| "[REDACTED]"))
            .field("no_judge", &self.no_judge)
            .field("context_from", &self.context_from)
            .finish()
    }
}

impl DoneRequest {
    #[must_use]
    pub fn new() -> Self {
        Self::default()
    }

    #[must_use]
    pub fn no_judge() -> Self {
        Self {
            answer: None,
            no_judge: true,
            context_from: Vec::new(),
        }
    }

    #[must_use]
    pub fn with_answer(mut self, answer: impl Into<String>) -> Self {
        self.answer = Some(answer.into());
        self
    }

    #[must_use]
    pub const fn with_no_judge(mut self, no_judge: bool) -> Self {
        self.no_judge = no_judge;
        self
    }

    #[must_use]
    pub fn with_context_from(mut self, session_dir: impl Into<PathBuf>) -> Self {
        self.context_from.push(session_dir.into());
        self
    }

    pub(crate) fn validate(&self) -> Result<(), ClientError> {
        if let Some(answer) = &self.answer
            && answer.contains('\0')
        {
            return Err(ClientError::InvalidRequest(
                "done answer must not contain NUL bytes",
            ));
        }
        for ctx in &self.context_from {
            if ctx.as_os_str().is_empty() || has_nul_os(ctx.as_os_str()) {
                return Err(ClientError::InvalidRequest(
                    "context_from session paths must be non-empty without NUL bytes",
                ));
            }
        }
        Ok(())
    }
}

/// Verifier backend selector for `FootworkClient::verify_take_proof_via_cli`.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Hash)]
pub enum VerifyBackend {
    #[default]
    Auto,
    Native,
    Pure,
}

impl VerifyBackend {
    #[must_use]
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Auto => "auto",
            Self::Native => "native",
            Self::Pure => "pure",
        }
    }

    #[must_use]
    pub fn parse(raw: &str) -> Option<Self> {
        match raw {
            "auto" => Some(Self::Auto),
            "native" => Some(Self::Native),
            "pure" => Some(Self::Pure),
            _ => None,
        }
    }
}

impl fmt::Display for VerifyBackend {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_str())
    }
}

/// Request options for `FootworkClient::verify_take_proof_via_cli`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct VerifyTakeProofRequest {
    pub export_dir: PathBuf,
    pub external_recorder: Option<ExternalRecorderFiles>,
    pub backend: VerifyBackend,
    pub allow_non_private: bool,
}

impl VerifyTakeProofRequest {
    #[must_use]
    pub fn new(export_dir: impl Into<PathBuf>) -> Self {
        Self {
            export_dir: export_dir.into(),
            external_recorder: None,
            backend: VerifyBackend::Auto,
            allow_non_private: false,
        }
    }

    #[must_use]
    pub fn with_external_recorder(mut self, files: ExternalRecorderFiles) -> Self {
        self.external_recorder = Some(files);
        self
    }

    #[must_use]
    pub const fn with_backend(mut self, backend: VerifyBackend) -> Self {
        self.backend = backend;
        self
    }

    #[must_use]
    pub const fn with_allow_non_private(mut self, allow_non_private: bool) -> Self {
        self.allow_non_private = allow_non_private;
        self
    }

    pub(crate) fn validate(&self) -> Result<(), ClientError> {
        if self.export_dir.as_os_str().is_empty() || has_nul_os(self.export_dir.as_os_str()) {
            return Err(ClientError::InvalidRequest(
                "export_dir must be non-empty without NUL bytes",
            ));
        }
        if let Some(ext) = &self.external_recorder {
            for path in [&ext.media, &ext.capture, &ext.frames] {
                if path.as_os_str().is_empty() || has_nul_os(path.as_os_str()) {
                    return Err(ClientError::InvalidRequest(
                        "external recorder paths must be non-empty without NUL bytes",
                    ));
                }
            }
        }
        Ok(())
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
